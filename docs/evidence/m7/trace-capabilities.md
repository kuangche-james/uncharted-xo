# M7 · Trace Capability Inventory

[Issue #270](https://github.com/kuangche-james/uncharted-xo/issues/270) · [M7 spec #226](https://github.com/kuangche-james/uncharted-xo/issues/226) · [Upstream research #206](https://github.com/kuangche-james/uncharted-xo/issues/206) · [Validator & CLI](../../../tools/evidence/README.md#trace-capability-inventory)

**Coverage:** 3 of 3 cloud environments probed.

## Platform Capability Matrix

| Platform | Record | Tested revision | Captured at (UTC) | Level 1 fallback | Level 2 instrumented | Synthetic spans | Level 3 native | Docker / Compose | Gaps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Claude Code Cloud | probed | [`67cc5b9`](https://github.com/kuangche-james/uncharted-xo/commit/67cc5b976e418e9cb1bfb82c93c7784040bc176f) | `2027-01-01T03:25:47.368230Z` | supported (verified) | supported (verified) | supported (verified) | unknown (unknown) | daemon down, compose ok | 5 |
| Codex Cloud | probed | [`66c46e2`](https://github.com/kuangche-james/uncharted-xo/commit/66c46e298a78395f4f8d8c2e1c6eeb3cac271199) | `2027-01-01T03:51:42.484102Z` | supported (verified) | supported (verified) | supported (verified) | unknown (unknown) | daemon up, compose ok | 4 |
| Antigravity Remote Agent | probed | [`c6e7e0e`](https://github.com/kuangche-james/uncharted-xo/commit/c6e7e0e2f90402ab72233e4bef2052c0d057f744) | `2027-01-01T04:57:45.189042Z` | supported (verified) | supported (verified) | supported (verified) | unknown (unknown) | daemon up, compose ok | 5 |

## Observation Layer Separation

| Layer | Kind | Backend required | What it proves | Boundary |
| --- | --- | --- | --- | --- |
| Level 1 standard evidence | `fallback` | no | Offline `review_attempts` and `first_capture` self-tests work without a collector. | Carries no provider spans or model timings; `first_capture` emits in memory only. |
| Level 2 repository instrumentation | `instrumented` | no | Local monotonic clock, OTLP JSON serialization, and atomic temp-replace-fsync write work offline. | Measures repository-controlled steps only; never native model spans. |
| Synthetic probe spans | `synthetic` | no | Dated root+child span linkage, nanosecond timestamp preservation, resource kind marking, and allowlist-only attributes round-trip locally in memory. | Proves pipeline shape only; never provider behavior, disk export, or spend. |
| Level 3 native provider telemetry | `native` | no | Provider-emitted model/tool spans, token counts, and timings when directly verified at runtime. | Unobserved hosted fields remain explicitly `unknown` (`null`). Never inferred from wall-clock session duration. |

## Per-Platform Capability Records

### Claude Code Cloud (`claude_code_cloud`)

- **Record file:** [`docs/evidence/m7/trace-capabilities/claude_code_cloud.json`](trace-capabilities/claude_code_cloud.json)
- **Tested revision:** [`67cc5b9`](https://github.com/kuangche-james/uncharted-xo/commit/67cc5b976e418e9cb1bfb82c93c7784040bc176f) (`working_tree`: clean)
- **Captured at:** `2027-01-01T03:25:47.368230Z`
- **Runtime:** `Linux` / `x86_64` / Python `3.13.18` / Docker: daemon down, compose ok
- **Backend required:** `false`
- **Fallback strategy:** `standard_evidence_and_repo_instrumentation` (Level 1: `supported`, assurance `verified`, method `runtime_probe`)
- **Allowlisted OTEL env names present (values never read):** none
- **Allowlisted platform env markers present (values never read):** `CLAUDECODE`, `CLAUDE_CODE_REMOTE`
- **Allowlisted tools present:** `claude`, `docker`, `git`, `python3`, `uv`
- **Allowlisted Python packages:** `opentelemetry-api==1.45.0`
- **Instrumented self-test:** `supported` (`verified`, monotonic `yes`, OTLP JSON round-trip `yes`, atomic write `yes`, duration `1.395 ms`)
- **Synthetic root+child self-test:** `supported` (`verified`, distinct `yes`, linkage `yes`, ns precision `yes`, allowlist only `yes`, duration `0.091 ms`)
- **Native provider telemetry:** `unknown` (assurance `unknown`, evidence method `none`, wall-clock inference `false`, upstream context: [https://github.com/kuangche-james/uncharted-xo/issues/206](https://github.com/kuangche-james/uncharted-xo/issues/206))
- **Recorded gaps:** `native_provider_spans_unobserved`, `native_otlp_env_not_configured`, `opentelemetry_sdk_not_installed`, `otel_collector_not_installed`, `docker_daemon_unavailable`

| Native field | Available | Assurance |
| --- | --- | --- |
| `native_otlp_export` | unknown | `unknown` |
| `trace_id` | unknown | `unknown` |
| `span_id` | unknown | `unknown` |
| `parent_span_id` | unknown | `unknown` |
| `model` | unknown | `unknown` |
| `input_tokens` | unknown | `unknown` |
| `cached_tokens` | unknown | `unknown` |
| `output_tokens` | unknown | `unknown` |
| `provider_cost_usd` | unknown | `unknown` |
| `model_spans` | unknown | `unknown` |
| `tool_spans` | unknown | `unknown` |
| `provider_timings` | unknown | `unknown` |

### Codex Cloud (`codex_cloud`)

- **Record file:** [`docs/evidence/m7/trace-capabilities/codex_cloud.json`](trace-capabilities/codex_cloud.json)
- **Tested revision:** [`66c46e2`](https://github.com/kuangche-james/uncharted-xo/commit/66c46e298a78395f4f8d8c2e1c6eeb3cac271199) (`working_tree`: clean)
- **Captured at:** `2027-01-01T03:51:42.484102Z`
- **Runtime:** `Linux` / `x86_64` / Python `3.12.14` / Docker: daemon up, compose ok
- **Backend required:** `false`
- **Fallback strategy:** `standard_evidence_and_repo_instrumentation` (Level 1: `supported`, assurance `verified`, method `runtime_probe`)
- **Allowlisted OTEL env names present (values never read):** none
- **Allowlisted platform env markers present (values never read):** none
- **Allowlisted tools present:** `codex`, `docker`, `git`, `python3`, `uv`
- **Allowlisted Python packages:** none
- **Instrumented self-test:** `supported` (`verified`, monotonic `yes`, OTLP JSON round-trip `yes`, atomic write `yes`, duration `9.134 ms`)
- **Synthetic root+child self-test:** `supported` (`verified`, distinct `yes`, linkage `yes`, ns precision `yes`, allowlist only `yes`, duration `0.099 ms`)
- **Native provider telemetry:** `unknown` (assurance `unknown`, evidence method `none`, wall-clock inference `false`, upstream context: [https://github.com/kuangche-james/uncharted-xo/issues/206](https://github.com/kuangche-james/uncharted-xo/issues/206))
- **Recorded gaps:** `native_provider_spans_unobserved`, `native_otlp_env_not_configured`, `opentelemetry_sdk_not_installed`, `otel_collector_not_installed`

| Native field | Available | Assurance |
| --- | --- | --- |
| `native_otlp_export` | unknown | `unknown` |
| `trace_id` | unknown | `unknown` |
| `span_id` | unknown | `unknown` |
| `parent_span_id` | unknown | `unknown` |
| `model` | unknown | `unknown` |
| `input_tokens` | unknown | `unknown` |
| `cached_tokens` | unknown | `unknown` |
| `output_tokens` | unknown | `unknown` |
| `provider_cost_usd` | unknown | `unknown` |
| `model_spans` | unknown | `unknown` |
| `tool_spans` | unknown | `unknown` |
| `provider_timings` | unknown | `unknown` |

### Antigravity Remote Agent (`antigravity_remote_agent`)

- **Record file:** [`docs/evidence/m7/trace-capabilities/antigravity_remote_agent.json`](trace-capabilities/antigravity_remote_agent.json)
- **Tested revision:** [`c6e7e0e`](https://github.com/kuangche-james/uncharted-xo/commit/c6e7e0e2f90402ab72233e4bef2052c0d057f744) (`working_tree`: clean)
- **Captured at:** `2027-01-01T04:57:45.189042Z`
- **Runtime:** `Linux` / `x86_64` / Python `3.12.16` / Docker: daemon up, compose ok
- **Backend required:** `false`
- **Fallback strategy:** `standard_evidence_and_repo_instrumentation` (Level 1: `supported`, assurance `verified`, method `runtime_probe`)
- **Allowlisted OTEL env names present (values never read):** none
- **Allowlisted platform env markers present (values never read):** `ANTIGRAVITY_APP_DATA_DIR`, `JULES_SESSION_ID`
- **Allowlisted tools present:** `docker`, `git`, `python3`, `uv`
- **Allowlisted Python packages:** `opentelemetry-api==1.45.2`
- **Instrumented self-test:** `supported` (`verified`, monotonic `yes`, OTLP JSON round-trip `yes`, atomic write `yes`, duration `12.918 ms`)
- **Synthetic root+child self-test:** `supported` (`verified`, distinct `yes`, linkage `yes`, ns precision `yes`, allowlist only `yes`, duration `0.214 ms`)
- **Native provider telemetry:** `unknown` (assurance `unknown`, evidence method `none`, wall-clock inference `false`, upstream context: [https://github.com/kuangche-james/uncharted-xo/issues/206](https://github.com/kuangche-james/uncharted-xo/issues/206))
- **Recorded gaps:** `native_provider_spans_unobserved`, `native_otlp_env_not_configured`, `opentelemetry_sdk_not_installed`, `otel_collector_not_installed`, `provider_cli_not_installed`

| Native field | Available | Assurance |
| --- | --- | --- |
| `native_otlp_export` | unknown | `unknown` |
| `trace_id` | unknown | `unknown` |
| `span_id` | unknown | `unknown` |
| `parent_span_id` | unknown | `unknown` |
| `model` | unknown | `unknown` |
| `input_tokens` | unknown | `unknown` |
| `cached_tokens` | unknown | `unknown` |
| `output_tokens` | unknown | `unknown` |
| `provider_cost_usd` | unknown | `unknown` |
| `model_spans` | unknown | `unknown` |
| `tool_spans` | unknown | `unknown` |
| `provider_timings` | unknown | `unknown` |

## Repeat the Check

Run on a clean checkout of the target revision in each cloud environment (`--allow-partial` is only for incremental collection before all three records exist):

```bash
python3 -B tools/evidence/trace_capabilities.py probe --platform <platform> --output docs/evidence/m7/trace-capabilities/<platform>.json
python3 -B tools/evidence/trace_capabilities.py render docs/evidence/m7/trace-capabilities --output docs/evidence/m7/trace-capabilities.md
python3 -B tools/evidence/trace_capabilities.py check --allow-partial docs/evidence/m7/trace-capabilities
python3 -B tools/evidence/trace_capabilities.py check docs/evidence/m7/trace-capabilities
python3 -B -m unittest discover -s tools/evidence -v
```

## Limitations

- `no_live_collector_or_backend_tested`: No live OpenTelemetry Collector or backend was tested; this inventory covers local capability probing only.
- `unobserved_native_fields_left_unknown`: All native provider telemetry fields without direct runtime proof remain explicitly unknown.
- `env_values_not_inspected_for_privacy`: Non-`PATH` environment variable values were never read or stored; only presence booleans for allowlisted variable names are recorded (`PATH` is read solely for executable lookup and child `git`/`docker` probes).
- `single_platform_runtime_probe_only`: Each JSON record reflects a single point-in-time run in its own cloud environment; repeat runs, drift, outage, and quota behavior were not measured.
- **Interpreter scope:** Python version and package presence reflect the interpreter running the probe, not necessarily `analytics/.venv`.
- **Docker readiness:** `docker info` and `docker compose version` do not prove container execution, image pulls, networking, CPU/memory, or disk capacity (left to [#272](https://github.com/kuangche-james/uncharted-xo/issues/272)).
- **No active native probe:** No provider-CLI or live-session telemetry capture was attempted, even where `claude` or `codex` CLIs are installed; native fields stay `unknown` until directly verified in [#271](https://github.com/kuangche-james/uncharted-xo/issues/271)+.
- **Platform label provenance:** When no allowlisted platform env marker is present (for example `codex_cloud`), platform identity is caller-declared via `--platform`.
- **Standard-field bundle scope:** Per-platform inventory of full #226 bundle metadata (`identity`, `role`, `issue`, `PR`, `GitHub references`, `tests`, `review outcomes`) and disk-exported OTLP bundles is deferred to [#271](https://github.com/kuangche-james/uncharted-xo/issues/271); CI and unit-test verification links live on [#270](https://github.com/kuangche-james/uncharted-xo/issues/270) and the corresponding PR.
- **Probe code version skew:** Claude Code Cloud, Codex Cloud ran on probe code from [`b632058`](https://github.com/kuangche-james/uncharted-xo/commit/b63205862125fea268c32d91f28ee086c27370a6) prior to [`71d1b07`](https://github.com/kuangche-james/uncharted-xo/commit/71d1b0752054d2f1f58e56a23fb89571510c4565): those runs checked `review_attempts` import callability (without a JSONL round-trip) and hardcoded `distinct_from_native_and_instrumented` (without checking resource/span attributes). Re-run on current `HEAD` for full parity.
