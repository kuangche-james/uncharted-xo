# Research note — offline trace replay for M5

[Question #206](https://github.com/kuangche-james/uncharted-xo/issues/206) · [Planning brief #203](https://github.com/kuangche-james/uncharted-xo/issues/203)

**Keep a sanitized bundle as the source for replay.** Use Langfuse as a rebuildable trace viewer. Require GitHub evidence and an identity record even when native telemetry is unavailable. This is a pinned source review. No containers, hosted sessions or network paths were tested.

## Candidate path

- Use [Collector Contrib v0.167.0][dist]. Separate the versioned evidence JSONL from an optional trace file. The [file exporter][file] writes one OTLP JSON batch per line with default JSON, no compression or encoding extension. Use a fresh path per run, flush and close before checksumming. The default truncates on reopen. Stage only complete immutable files.
- Configure the [alpha `otlp_json_file` receiver][reader] with an explicit include glob, `start_at: beginning`, `include_file_name: false`, persisted offsets and `replay_file: false`. The defaults start at the end and split records over 1 MiB. Prevalidate each line below that limit. For optional live collection, [`otlp`][live] accepts HTTP on 4318 or gRPC on 4317. Keep it local or require authenticated TLS. Send live and imported traces through the same privacy checks.
- Use [`otlp_http`][http] with base URL `http://langfuse-web:3000/api/public/otel` on an isolated Compose network. It appends `/v1/traces`. Inject the [Bearer credential, project ID and ingestion version 4][headers] only at the trusted exporter. [Langfuse v4.104.0][route] accepts [protobuf or JSON][decode]. Missing or empty `resourceSpans` can succeed without ingestion. Malformed span IDs or collections can reject the entire batch with HTTP 400. Keep logs and metrics separate. The [metrics handler][metrics] is empty.
- [Compose][compose] runs web and worker backed by PostgreSQL, ClickHouse, Redis and MinIO. AI Gateway is the seventh service and outside this trace path. [Upstream sizing][size] for the full stack starts at 4 cores, 16 GiB RAM and 100 GiB disk. Allow extra capacity for Collector queues. Measure local peak usage before adopting. Replace defaults, restrict ports, disable outbound telemetry and lock image digests before testing.

## What survives

Require [valid trace and span IDs, parent links and both Unix nanosecond times][proto]. Preserve the original decimal time strings in the bundle. The [reader code][readcode] decodes traces and appends file attributes without regenerating IDs or timestamps. Langfuse [maps the three IDs][ids]. Its [TypeScript converter][times] reduces precision to milliseconds, copies a lone endpoint to the missing side, and falls back to batch or current time if both are missing. The [native path][native] also has fallback and drop logic. Reject missing or reversed times before replay. Store import time separately.

**Count by project, trace ID and span ID.** Langfuse [stages each upload under a fresh object key and queues a new job][stage]. The [events table][table] uses ReplacingMergeTree with start time in the sort key. [Upstream replay tests][tests] explicitly exclude MergeTree deduplication. Exactly-once delivery remains unproven. Keep a manifest of expected keys, payload hashes and bundle digest. Skip verified repeats, quarantine conflicting payloads and reconcile uncertain live deliveries before replay.

**Recover by readback.** The [file callback][readcode] reports decode or consumer errors but returns nil. [Persistent sending queues][queue] resume after restart, yet full disks or queues can lose data before retries. Alert on errors, retain the bundle and retry only missing keys after worker readback. Quarantine invalid batches for correction. A file offset or HTTP success alone cannot establish completion.

## Provider evidence

The cited clients expose possibilities. Native OTLP access, export permission, stable IDs, parentage and original times in each named hosted environment remain **unknown** until a controlled capture there.

| Environment | Evidence from upstream | Still unknown in hosted runs |
| --- | --- | --- |
| Codex Cloud | [Codex rust-v0.180.0][codex] supports trace export. [Session code][cxdata] records model metadata, response token counts and a separate estimated cost metric with conversation and turn IDs. | Which client fields reach the sandbox or collector, billed cost |
| Claude Code Cloud | [Anthropic changelog][claude] documents request span tokens and per-attempt `cost_usd` events. [Model and response ID][model] can differ from trace identity. | Session correlation, model, tokens and cost export |
| Antigravity Remote Agent | [Remote CLI][remote] exposes workspace VCS metadata to status scripts. [Python SDK][sdk] builds session and turn spans in instrumented applications. | Remote agent tracing, execution ID, model, tokens and cost |

For all three, capture agent, environment, role, operator, issue, SHA and execution reference in the [required identity record][brief]. Attach source and verified, declared or unknown status per field. Preserve missing model, usage and cost as null. Never infer a native model span from GitHub timing.

## Privacy and acceptance proposal

Before writing or forwarding, construct only typed allowlisted metadata with fixed span names. Reject prompts, outputs, code, tools' arguments, credentials, free text, events, links, status messages and unapproved resource or scope fields. Apply [transform allowlists with failure propagation][transform] again before export. The default ignores transform errors. Keep opt-in evaluation content separate.

Apply the [30-day raw limit][brief] from original capture across staging, queues, objects, databases and backups. The [retention scheduler][retention] exits without an enterprise license. Use external expiry and disposable local volumes with verified purge even when Compose is offline. Keep sanitized historical evidence separately.

Before enabling a provider, replay a dated root and child twice, interrupt the worker, restart Collector, and inject one malformed batch and a synthetic secret marker. Require two distinct expected spans with correct parentage and times within 1 ms, no duplicate totals, no leaked marker, explicit rejection accounting, successful recovery and a verified expiry drill. Record actual results per provider, including the metadata-only fallback.

[dist]: https://github.com/open-telemetry/opentelemetry-collector-releases/blob/v0.167.0/distributions/otelcol-contrib/manifest.yaml
[proto]: https://github.com/open-telemetry/opentelemetry-proto/blob/0373fe874d44dc914aff4d7e9bc1e064d4a10a50/opentelemetry/proto/trace/v1/trace.proto#L90-L202
[brief]: https://github.com/kuangche-james/uncharted-xo/issues/203
[file]: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/12e6ffebc669eb1ff62351328dc39b0fd1816791/exporter/fileexporter/README.md
[reader]: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/12e6ffebc669eb1ff62351328dc39b0fd1816791/receiver/otlpjsonfilereceiver/README.md
[live]: https://github.com/open-telemetry/opentelemetry-collector/blob/4dccf43b584079dac758d402948213a91d34bb04/receiver/otlpreceiver/README.md
[http]: https://github.com/open-telemetry/opentelemetry-collector/blob/4dccf43b584079dac758d402948213a91d34bb04/exporter/otlphttpexporter/README.md
[headers]: https://github.com/langfuse/langfuse-docs/blob/544febc035e9a75181ef9fc803238145b8a03f13/content/integrations/native/opentelemetry/index.mdx#L22-L59
[route]: https://github.com/langfuse/langfuse/blob/55d27b274ff35580877c2d347d397d5f3c4f88bb/web/src/pages/api/public/otel/v1/traces/index.ts
[decode]: https://github.com/langfuse/langfuse/blob/55d27b274ff35580877c2d347d397d5f3c4f88bb/web/src/server/otel/processOtelIngestion.ts#L49-L222
[metrics]: https://github.com/langfuse/langfuse/blob/55d27b274ff35580877c2d347d397d5f3c4f88bb/web/src/pages/api/public/otel/v1/metrics/index.ts
[compose]: https://github.com/langfuse/langfuse/blob/55d27b274ff35580877c2d347d397d5f3c4f88bb/docker-compose.yml
[size]: https://github.com/langfuse/langfuse-docs/blob/544febc035e9a75181ef9fc803238145b8a03f13/content/self-hosting/deployment/docker-compose.mdx#L39-L48
[readcode]: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/12e6ffebc669eb1ff62351328dc39b0fd1816791/receiver/otlpjsonfilereceiver/file.go#L174-L218
[ids]: https://github.com/langfuse/langfuse/blob/55d27b274ff35580877c2d347d397d5f3c4f88bb/packages/shared/src/server/otel/OtelIngestionProcessor.ts#L472-L491
[times]: https://github.com/langfuse/langfuse/blob/55d27b274ff35580877c2d347d397d5f3c4f88bb/packages/shared/src/server/otel/OtelIngestionProcessor.ts#L4335-L4471
[native]: https://github.com/langfuse/langfuse/blob/55d27b274ff35580877c2d347d397d5f3c4f88bb/packages/native/src/otel/events/build.rs#L315-L389
[stage]: https://github.com/langfuse/langfuse/blob/55d27b274ff35580877c2d347d397d5f3c4f88bb/packages/shared/src/server/otel/OtelIngestionProcessor.ts#L396-L432
[table]: https://github.com/langfuse/langfuse/blob/55d27b274ff35580877c2d347d397d5f3c4f88bb/packages/shared/clickhouse/migrations/canonical/0039_create_events_full.up.sql#L112-L116
[tests]: https://github.com/langfuse/langfuse/blob/55d27b274ff35580877c2d347d397d5f3c4f88bb/worker/src/features/otel-ingestion/README.md#L18-L34
[queue]: https://github.com/open-telemetry/opentelemetry-collector/blob/4dccf43b584079dac758d402948213a91d34bb04/exporter/exporterhelper/README.md
[codex]: https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/otel/README.md
[cxdata]: https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/otel/src/events/session_telemetry.rs#L454-L743
[claude]: https://github.com/anthropics/claude-code/blob/c0b4966359f4063b7c3fbf190e8fa3aa31c10c60/CHANGELOG.md#L483-L485
[model]: https://github.com/anthropics/claude-code/blob/c0b4966359f4063b7c3fbf190e8fa3aa31c10c60/CHANGELOG.md#L717
[remote]: https://github.com/google-antigravity/antigravity-cli/blob/bd19bb8ddc09cb755b6f1c9e311b501013d4200d/CHANGELOG.md#L9
[sdk]: https://github.com/google-antigravity/antigravity-sdk-python/blob/97c5c53d0741c601ea8c2401497cad3b5ee8dc98/google/antigravity/utils/otel.py#L87-L127
[transform]: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/12e6ffebc669eb1ff62351328dc39b0fd1816791/processor/transformprocessor/README.md#L71-L125
[retention]: https://github.com/langfuse/langfuse/blob/55d27b274ff35580877c2d347d397d5f3c4f88bb/worker/src/ee/dataRetention/handleDataRetentionSchedule.ts#L9-L17
