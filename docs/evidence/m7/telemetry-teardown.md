# Telemetry teardown

[Issue #276](https://github.com/kuangche-james/uncharted-xo/issues/276) checks that the
[temporary Jaeger host](telemetry-host.md) stops using resources after a demo.
[trace_teardown.py](../../../tools/evidence/trace_teardown.py) inspects the machine from
outside the demo, so it also works after a crash or a forced stop. It only reads.

## Result

On 1 January 2027 UTC the owner approved one run in a Claude Code Cloud session (Linux x86-64,
CPython 3.12.3). It used [d0fcb75](https://github.com/kuangche-james/uncharted-xo/commit/d0fcb75cbf544305a689441e3f19da2db32a58f7)
and Jaeger 2.23.0, with synthetic data only.

| Step | Check | Processes | Ports | Folders |
| --- | --- | ---: | ---: | --- |
| Before the demo | `verified` | 0 | 0 | none |
| After the [rebuild demo](trace-replay.md#repeat-the-rebuild), which exited 0 | `verified` | 0 | 0 | none |
| After a second demo whose runner was killed with SIGKILL | `partial` | 2 | 3 | `xo-demo` 180,347,288 bytes, `xo-host` 136, `xo-rebuild` 124,195 |
| After the cleanup below | `verified` | 0 | 0 | none |

The demo ran two Jaeger hosts one after the other, which stopped in 8 ms and 3 ms. Linux reported 0 bytes of
storage writes for both. The killed run left what a crash would leave: the `timeout`
supervisor, Jaeger with its three open ports, the credentials, the synthetic bundles and the
download. Stopping the supervisor stopped Jaeger too. The same check found all of it, so its
`verified` is more than an empty answer.

The download was moved out of the checked folders for the second check, because the
killed run still needed it. It was deleted in the cleanup.

<details>
<summary>Sanitized output</summary>

Demo:

```json
{"original": {"cpu_seconds": 0.57, "events": 50, "peak_rss_kib": 59164, "shutdown_ms": 8, "spans": 10, "startup_ms": 56, "storage_write_bytes": 0, "traces": 5}, "platform": "claude_code_cloud", "rebuilt": {"cpu_seconds": 0.31, "events": 10, "peak_rss_kib": 58204, "shutdown_ms": 3, "spans": 2, "startup_ms": 52, "storage_write_bytes": 0, "traces": 1}, "removed": {"diagnostic": 1, "erased": 1, "revoked": 1, "telemetry": 1}, "state": "verified", "tested_revision": "d0fcb75cbf544305a689441e3f19da2db32a58f7"}
```

Check after the killed run:

```json
{"state": "partial", "platform": "claude_code_cloud", "processes": [{"pid": 3519, "listeners": 0}, {"pid": 3520, "listeners": 3}], "folders": [{"kind": "xo-demo", "count": 1, "bytes": 180347288}, {"kind": "xo-host", "count": 1, "bytes": 136}, {"kind": "xo-rebuild", "count": 1, "bytes": 124195}], "unread": []}
```

Check before the demo, after it and after the cleanup, the same each time:

```json
{"state": "verified", "platform": "claude_code_cloud", "processes": [], "folders": [], "unread": []}
```

</details>

### Limits

- This covers one session. The earlier demos ran in other temporary sessions that can't be
  inspected from here. Their own records report a clean shutdown,
  or an exit 0 that requires one: [host check](telemetry-host.md#result),
  [replay on three platforms](trace-replay.md#recorded-results), [interrupted delivery](trace-replay.md#recover-interrupted-delivery)
  and [rebuild](trace-replay.md#rebuild-after-expiry).
- The run had no browser step, because this host has no `/usr/bin/chromium`. The
  [host check](telemetry-host.md#result) covers the browser on Codex Cloud.

### Costs for #228

- This run bought and created no service, disk or address.
- What the cloud sessions themselves cost is unknown, and stays unknown until the cost work in
  [#228](https://github.com/kuangche-james/uncharted-xo/issues/228) reads it. It is not zero.

### Owner decision

On 1 January 2027 the owner accepted that the demo stopped consuming resources, with the limits
above and the unknown session costs left to #228.

## Repeat the check

Run it with Python 3.12 or later in the same session and as the same user as the demo, after
the demo's command has returned. First require the demo's own exit 0 and `verified` result,
because this check can't tell that a demo ever ran. Run the check as its own command without a
pipe, and not while the offline tests run, because they create demo folders for a moment. Set
`--platform` to the actual session, one of `codex_cloud`, `claude_code_cloud` or
`antigravity_remote_agent`.

```bash
python3 -B tools/evidence/trace_teardown.py --platform claude_code_cloud
```

| State | Exit | Meaning |
| --- | ---: | --- |
| `verified` | 0 | The check read every process visible to this user and both folders, and found nothing from a demo. |
| `partial` | 1 | Something remains. `processes` gives each process ID and how many TCP ports it listens on, and `folders` the count and bytes per kind. `null` means that the number could not be read, and `unread` names any other gap. |
| `unverifiable` | 1 | Nothing was found, but `unread` names what the check could not read. |

It looks for processes with a demo folder or the demo's Jaeger configuration in their
arguments, and for `xo-host`, `xo-replay`, `xo-rebuild` and `xo-demo`
followed by `-` or `.` in `/dev/shm` and `/tmp`. The shells that started the check are left
out, because they can quote those paths.

After `partial`, look at each listed process with `ps -p <pid> -o args`, since an editor with
the configuration open is listed too. Stop those that belong to the demo, confirm that they
exited, remove only this run's folders and run the check again until it reports `verified`.

## What can remain

| Part | Where it lives | After teardown |
| --- | --- | --- |
| Jaeger, its receiver and query service | One process, three loopback ports | Checked |
| Queue and stored traces | Memory of that process. The configuration has no persistent queue or volume. | Gone with the process. Nothing persists while the host is stopped. If only the runner dies, `timeout` still stops Jaeger after 60 seconds, or 72 at most. |
| Credentials and synthetic bundles | Private folders in `/dev/shm` | Checked. After a crash they stay until someone removes them or the session's machine goes away. |
| Jaeger download and browser client | `/tmp/xo-demo.*` or `/tmp/xo-replay.*` | Checked |
| uv's package cache, if the browser check ran | The user's cache folder | Not checked. It holds public packages and no trace data. |
| Folders of an offline test that was killed | `/tmp/tmp*`, or a demo folder | Only demo folders are checked. Both hold synthetic test data. |
| Sanitized receipts | This repository and its pull requests | Kept on purpose, without an end date. They hold measurements, digests and no spans. |
