# Temporary trace inspection on Codex Cloud

[Issue #272](https://github.com/kuangche-james/uncharted-xo/issues/272) · [M7 specification](https://github.com/kuangche-james/uncharted-xo/issues/226) · [Host check](../../../tools/evidence/host/check.py) · [Configuration](../../../tools/evidence/host/jaeger.yaml)

The owner approved this existing Codex Cloud Linux workspace for a temporary Jaeger demo on 1 January 2027. Only freshly generated synthetic spans may enter the in-memory store. Keep only sanitized measurements. No public listener, sensitive capture, paid provisioning or retained bundle was authorized. Obtain approval again before using another host or retaining data.

## Result

On 1 January 2027 UTC, the host check at `10e9b2611b6b1c36acb5b62181dcbc6a2c4c4eec` passed on Linux x86-64 with a four-CPU quota and 16 GiB memory limit. One local Jaeger 2.23.0 process provided the OTLP receiver, memory store and query service.

| Observation | Result |
| --- | --- |
| Launch to protected HTTP response | 107 ms |
| OTLP submission through independent readback, including two denied queries | 303.0 ms |
| Stored trace | Exactly two expected spans with the original trace ID, span IDs, operations and child-to-root link. Both endpoints of each span were within 1 ms. |
| Access | Both anonymous and wrong-role requests returned HTTP 401 on ingestion and query. A fresh Chromium context got 401 on the trace page. The reader saw both operations. |
| Server counters just before shutdown | 6.36 CPU seconds, 64,688 KiB peak resident memory, 0 bytes of storage writes reported by Linux |
| Stop and verify three closed listeners | 19 ms, exit 0. The private temporary directory was removed. |
| Interrupted run | Sent SIGTERM to the runner at `ready`. It exited 143 after stopping Jaeger and checking the listeners. The temporary directory disappeared. |

A separate interruption probe stopped just the supervisor. The runner failed the demonstration and the listener closed. A controlled loopback test dropped a browser request after authentication. Inspection failed and the synthetic credential marker was absent from stdout and stderr. An offline regression in [test_telemetry_host.py](../../../tools/evidence/test_telemetry_host.py) checks that the root has no references and the child has exactly one parent.

These are single-run measurements. CPU and memory cover Jaeger only. They exclude Chromium, the test driver and downloading the binary. No additional service was purchased. Provider resource charges are unknown. The checks exercise one destination with one fresh trace. Three-platform reconciliation, retries, expiry, rebuild and final teardown remain separate M7 work.

## Repeat on an approved host

Use a trusted, single-user Linux x86-64 session with loopback networking, a memory-backed `/dev/shm`, readable `/proc`, GNU timeout, prlimit and procps. The tested client was CPython 3.12.14 with system bcrypt via `crypt` (removed in Python 3.13), Playwright 1.62.0 and Chromium 156.0.8078.79 at `/usr/bin/chromium`. Use a clean environment without debug logging or proxy credentials. Use uv to install the [hash-locked client](../../../tools/evidence/host/requirements.txt) in a disposable environment. No extra Python dependency is required by the offline suites.

**Stop before leaving the session.** Ctrl-C or SIGTERM to the Python runner requests cleanup. The runner stops Jaeger on success and failure. A separate GNU timeout sends TERM after 60 seconds and KILL after another 12. A forced exit fails the demo. After an abrupt host interruption, check for a surviving Jaeger process and private `xo-host-*` folder in `/dev/shm` before reusing the host. Remove only this run's files after confirming its process stopped. The [teardown check](telemetry-teardown.md#repeat-the-check) reports both.

From the repository root, verify the [release](https://github.com/jaegertracing/jaeger/releases/tag/v2.23.0) before extracting the executable into a fresh temporary directory.

```bash
(
  set -eu
  demo=$(mktemp -d /tmp/xo-demo.XXXXXXXX)
  trap 'rm -rf -- "${demo:?}"' EXIT
  uv venv --python python3.12 "$demo/client"
  uv pip sync --python "$demo/client/bin/python" --only-binary :all: --require-hashes tools/evidence/host/requirements.txt
  curl --fail --location --max-time 120 --output "$demo/archive.tgz" \
    https://github.com/jaegertracing/jaeger/releases/download/v2.23.0/jaeger-2.23.0-linux-amd64.tar.gz
  echo "4b7bd152ed31d2205e4e73b873d289c61cd3fabaecc86443070143448d40b753  $demo/archive.tgz" | sha256sum -c -
  tar -xOf "$demo/archive.tgz" jaeger-2.23.0-linux-amd64/jaeger > "$demo/jaeger"
  chmod 700 "$demo/jaeger"
  "$demo/client/bin/python" -IB tools/evidence/host/check.py "$demo/jaeger"
)
```

Require exit 0 and the final JSON measurements. The initial `ready` line alone only indicates that the UI challenged an anonymous request. To repeat the interruption check, send SIGTERM to the runner immediately after that line in a separate run and check the status and temporary directory as above.

## Interface and limits

- Send OTLP JSON to `POST /v1/traces` as the writer. Independently read `GET /api/traces/{traceID}` as the reader. The authenticated browser loads `/trace/{traceID}` and renders the two names. The check routes the reader header only to the local UI origin. The query gRPC listener is configured with the same reader authentication. This check exercises the HTTP interfaces.
- Every port binds to IPv4 loopback. The runner generates per-run credentials and stores only bcrypt verifiers in its private temporary folder. Basic authentication here relies on local isolation. Never forward these ports. Remote OTLP requires a separately approved authenticated TLS path.
- Disable query self-tracing to avoid exporting internal traces to a default collector. Limit requests to 64 KiB, the store to ten traces and Jaeger to two Go execution slots, 30 CPU seconds, 2 GiB address space and a 128 MiB Go memory target. Disable core dumps and regular file growth. No queue, persistent volume or background deployment is required.
- Keep the ingestion payload independent of the reader. Another destination can replace the Jaeger configuration, query mapping and browser check while preserving the synthetic OTLP contract.
