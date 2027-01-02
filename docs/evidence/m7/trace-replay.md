# Replay disconnected review traces

[Issue 273](https://github.com/kuangche-james/uncharted-xo/issues/273) checks what survives two
submissions of the same [synthetic bundle](disconnected-traces.md) to the
[temporary host](telemetry-host.md). A successful upload alone proves no readback.

## Recorded results

All three platforms ran the [same revision](https://github.com/kuangche-james/uncharted-xo/commit/660799e0c6a3e2843e6df289d4e655d9dbf21232)
(`660799e`) on 1 January 2027 UTC. Each passed 19 focused tests and submitted
each of three bundles twice. All 18 independent queries returned exactly
two linked spans. The completed, outage and quota histories contained 10,
8 and 10 events respectively, with each event ID present once per read.

The times below cover both submissions and readbacks for each scenario, in
milliseconds. The links lead to the sanitized receipts.

| Platform | Python | Completed | Outage | Quota |
| --- | --- | ---: | ---: | ---: |
| [Codex Cloud](#codex-cloud-receipt) | 3.12.14 | 605.8 | 440.7 | 650.9 |
| [Claude Code Cloud](https://github.com/kuangche-james/uncharted-xo/pull/491#issuecomment-8281315009) | 3.12.3 | 303.3 | 294.9 | 299.7 |
| [Antigravity Remote Agent](https://github.com/kuangche-james/uncharted-xo/pull/491#issuecomment-8281392149) | 3.12.16 | 362.4 | 358.7 | 363.4 |

Every history preserved the finding, reply, superseded verification and
cancellation. The final events were `verified`, `provider_unavailable` and
`quota_stop` respectively. The outage and quota reviews remain unresolved.

All three runs reported clean shutdown and removal of temporary folders.
Linux reported 4,096 bytes of storage writes for Jaeger on Claude Code Cloud
and zero on the other hosts. The counter cannot identify the data written
or establish whether anything persisted.

### Codex Cloud receipt

<details>
<summary>Sanitized output from the same procedure</summary>

```json
{
  "cpu_seconds": 1.66,
  "peak_rss_kib": 59044,
  "receipts": [
    {
      "captured_at": "2027-01-01T12:26:59.739422475Z",
      "checksums_sha256": "85e09c14624027484961c46161ca314250cb773ebae3371185884217fe2cf5f5",
      "event_count": 10,
      "events_read": 10,
      "platform": "codex_cloud",
      "replay_ms": 605.8,
      "scenario": "completed",
      "span_count": 2,
      "submissions": 2,
      "terminal": "verified",
      "tested_revision": "660799e0c6a3e2843e6df289d4e655d9dbf21232"
    },
    {
      "captured_at": "2027-01-01T12:27:00.358373736Z",
      "checksums_sha256": "5b1099ed0228396ee173be0863f742ef1bfc0fae0b44d885799b6bfce685d5a8",
      "event_count": 8,
      "events_read": 8,
      "platform": "codex_cloud",
      "replay_ms": 440.7,
      "scenario": "outage",
      "span_count": 2,
      "submissions": 2,
      "terminal": "provider_unavailable",
      "tested_revision": "660799e0c6a3e2843e6df289d4e655d9dbf21232"
    },
    {
      "captured_at": "2027-01-01T12:27:00.809443475Z",
      "checksums_sha256": "c12bbb5d247e87ab587ce4c4ff2936c2e51df5e053ba35fde73a47835572009a",
      "event_count": 10,
      "events_read": 10,
      "platform": "codex_cloud",
      "replay_ms": 650.9,
      "scenario": "quota",
      "span_count": 2,
      "submissions": 2,
      "terminal": "quota_stop",
      "tested_revision": "660799e0c6a3e2843e6df289d4e655d9dbf21232"
    }
  ],
  "shutdown_ms": 17,
  "startup_ms": 109,
  "state": "verified",
  "storage_write_bytes": 0
}
```

</details>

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

## Recover interrupted delivery

[Issue 274](https://github.com/kuangche-james/uncharted-xo/issues/274) uses
the same local host and synthetic inputs. Follow the procedure above, adding
`--interrupt` to the final Python command inside the temporary directory's
lifetime. Run the offline suite separately from the repository root with
`python3 -B -m unittest discover -s tools/evidence -p test_trace_replay.py`.

On Codex Cloud at [f9377fb](https://github.com/kuangche-james/uncharted-xo/commit/f9377fb1670b3e9ef45cdbd6d416bb752f84eaee),
40 offline tests passed. Both modes exited zero on the pinned Jaeger host.
These are single interrupted runs. Each source contains two spans.

| Scenario | Source events | Events read | Spans read | Missing | Replay ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Completed | 10 | 10 | 2 | 0 | 434.8 |
| Outage | 8 | 8 | 2 | 0 | 424.8 |
| Quota | 10 | 10 | 2 | 0 | 449.4 |

A controlled relay forwards the root, withholds the child and drops the
acknowledgement. The caller sees a timeout. A separate reader must see
the exact root before the relay can send the child. After that single retry
the reader must match the whole source, even if Jaeger returns a separate
resource group for each POST. Resource and scope metadata must agree.
Only a complete trace earns one history. Usage and cost stay unknown.

Call `resume(path, receipt, destination)` with the original single-writer
adapter and ledger. A complete read needs no POST. An absent or lagging
read alone never authorizes one. The optional `confirmed_missing(trace)`
must report the current set of span IDs the relay knows did not reach
the store. Remove an ID from that set before forwarding it. Recovery
checks the report again before awarding credit.
An ordinary Jaeger query cannot establish that guarantee. Recovery checks
the remaining spans independently and revalidates the source before sending.
Both the original request and a retry consume their slots before transmission.
Later calls can check an uncertain retry without sending again. A verified
trace cannot earn credit again on the same adapter. If the deliberate
second full POST is interrupted, the first copy could mask an in-flight
duplicate. Recovery cannot verify that trial.

When every span was lost, the store holds no trace. Jaeger 2.23.0 answers that
query with status 404 and this body, followed by a newline
(`returnTraces` in `apiv3/http_gateway.go` at its commit `d723f91`, read from the
source and not yet seen on a live host):

```json
{"error":{"httpCode":404,"message":"No traces found"}}
```

Of all 404 answers only that exact one counts as an empty store, and only as the
last answer of the five-second budget. If the relay also reports every span
missing, recovery sends the whole batch once more and verifies it. Without that
report the trial stays `unverifiable` and nothing is sent. If the retry is lost as
well, later calls report `partial` and never send again. Any other error is never
read as an empty store ([#506](https://github.com/kuangche-james/uncharted-xo/issues/506)).
Only offline tests cover this. The `--interrupt` relay always forwards the root, so
a run on the host never reaches it.

The exercise interrupts forwarding inside one disposable session. It cannot
recover a lost ledger after a process or host restart. No live provider,
external destination or durable store participates.

## What the check proves

[replay](../../../tools/evidence/trace_replay.py) accepts the capture path,
trusted receipt and single-writer destination. It checks the generation
before each POST, including expiry, and sends only the validated bytes.
The disposable ledger binds both attempts to the destination instance,
namespace, bundle ID and digest, trace and span IDs and canonical payload
hash. Reusing a trace in a later call on the same adapter fails closed.
The ledger lives only as long as the demonstration. Use the [recovery procedure](#recover-interrupted-delivery) for an interrupted trial.

Jaeger 2.23.0 receives OTLP JSON at `POST /v1/traces`. A separate reader
credential queries `GET /api/v3/traces/{traceID}` after each POST, with a
five-second polling budget. The Linux runner reserves the main thread and
SIGALRM to limit each complete HTTP exchange to two seconds or the remaining
polling time, whichever is shorter. The reader returns OTLP JSON. Comparison allows
the default Jaeger service name, empty status and reordered lists. Start,
end and duration must each agree within 1 ms. Exact event timestamps, IDs,
predecessors, attributes and counts reconstruct the history by PR, head,
reviewer, assignment, attempt and finding. A partial history earns no credit.

- **verified** means both full reads matched in the repeat trial. Recovery
  needs one complete match after a lost acknowledgement, or a match for
  the surviving spans followed by a complete match after retry. Conflicting
  relay evidence prevents credit. Only one history is returned.
- **partial** means a query exposed a discrepancy such as a missing span.
- **failed** means a blocking input, submission or host error.
- **unverifiable** means the reader supplied no independent proof.

The check measures logical query results. It cannot establish physical row
counts or remote durability. No provider runs. Token and cost values remain
unknown, and replay creates no billable events. The platform and revision
are caller declarations. The fixture has no native or live overlap data.

### Not tested in M7

- **Faults.** Only the relay above interrupted a delivery. Nothing restarted Jaeger during a
  delivery or filled its store, queue or memory. There is no measurement of throughput, queue
  use, drops or database growth ([#510](https://github.com/kuangche-james/uncharted-xo/issues/510)).
- **The final code in every mode.** Each recorded run used the code that its own pull request
  merged. Later M7 pull requests changed `trace_replay.py` and `host/check.py`. The rebuild ran again on the final
  code for the [teardown check](telemetry-teardown.md#result). The three-platform replay,
  `--interrupt` and the [browser check](telemetry-host.md#result) did not.
- **Rejected input on a live host.** Malformed batches and synthetic secrets were rejected in
  offline tests only.

## Rebuild after expiry

[Issue 275](https://github.com/kuangche-james/uncharted-xo/issues/275) tests
whether a fresh destination can bring back excluded data. On 1 January 2027,
Codex Cloud ran [9ce2063](https://github.com/kuangche-james/uncharted-xo/commit/9ce2063936760a7d91d544a46e993c1b48c74190)
with Jaeger 2.23.0. Both authenticated queries matched the verified inventory.

| Store | Traces | Spans | Events | Start / stop (ms) | CPU (s) | Peak RSS (KiB) | Storage writes (bytes) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 5 | 10 | 50 | 155 / 8 | 0.73 | 59,420 | 0 |
| Rebuilt | 1 | 2 | 10 | 102 / 17 | 0.44 | 57,912 | 0 |

The first host stopped and its in-memory store disappeared before the
fixture clock advanced. The runner checked the source inventory one
nanosecond before each change and again at the change. It removed the
diagnostic stand-in on day 7, revoked one trace on day 8, erased another
on day 9 and expired the oldest telemetry on day 30. The survivor was
captured on day 1, so it still had one day left. Replay never renews it.

The second host used fresh credentials and a new instance ID. The reader
checked an empty service list before ingestion. After ingestion it queried
the entire synthetic service through `/api/v3/traces`, including a search
limit of nine for at most five expected traces. Each returned resource had
to match one verified OTLP batch under the comparison rules above. Missing,
extra or duplicate traces fail the exercise. Each host keeps its own
in-memory delivery ledger. The reader polls for up to five seconds for
the expected trace count. A discrepancy is `partial`, missing independent
proof is `unverifiable` and a blocked run is `failed`. None earns credit.

### Repeat the rebuild

Run `python3 -B -m unittest discover -s tools/evidence -p test_trace_rebuild.py`
offline. For real readback follow [the approved host procedure](#repeat-on-each-platform),
substituting `tools/evidence/trace_rebuild.py` for `tools/evidence/trace_replay.py`
in the final command. Require exit zero, `state` equal to `verified`, the
counts above and one removal for each reason. After interruption check
`/dev/shm` for both `xo-host-*` and `xo-rebuild-*` directories. Keep only
sanitized measurements.

The clock, revocation and erasure requests are local to this single-writer
exercise. All five inputs are freshly generated synthetic metadata. One
uses a stricter seven-day lifetime to model diagnostics without collecting
any. The runner removes its private copies on temporary memory storage.
This demonstrates logical expiry with the service stopped. It does not
test persistent storage, third-party backups, physical erasure or a
production scheduler. Resource counters cover Jaeger alone. Costs remain
unknown. [Telemetry teardown](telemetry-teardown.md) checks what stays on the host.
